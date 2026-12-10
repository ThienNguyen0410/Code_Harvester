"""
Functional Test Case Generator
==============================

A dependency-free prototype for the test-generation workflow:

    Stage 1: Requirement Decomposition (AI - external)
    Stage 2: Behavior / Constraint Analysis (AI - external)
    Stage 3: Traditional Testing Engines (implemented here)
    Stage 4: Test Case Refinement (deterministic baseline; can be replaced/enhanced by AI)
    Stage 5: Rule-based Validation (implemented here; AI validation is an extension point)

Run:
    python test_case_generator.py

The example models a money-transfer requirement. The code intentionally does NOT
invent unspecified business rules (for example, whether failed transfers create
audit/transaction records).
"""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import dataclass, asdict
from itertools import product
from typing import Any, Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Input contracts: outputs expected from Stage 1 and Stage 2
# ---------------------------------------------------------------------------

EXAMPLE_IR: Dict[str, Any] = {
    "functionality": "Transfer money between bank accounts",
    "inputs": [
        {"name": "senderId", "type": "string"},
        {"name": "receiverAccount", "type": "string"},
        {"name": "amount", "type": "number", "unit": "VND"},
        {"name": "otp", "type": "string"}
    ],
    "constraints": [
        {
            "id": "C_AUTH",
            "type": "boolean",
            "field": "sender_authenticated",
            "operator": "==",
            "value": True,
            "description": "Sender must be authenticated",
            "provenance": "explicit"
        },
        {
            "id": "C_RECEIVER",
            "type": "boolean",
            "field": "receiver_valid",
            "operator": "==",
            "value": True,
            "description": "Receiver account must be valid",
            "provenance": "explicit"
        },
        {
            "id": "C_AMOUNT_POSITIVE",
            "type": "numeric",
            "field": "amount",
            "operator": ">",
            "value": 0,
            "description": "Amount must be greater than 0",
            "provenance": "explicit"
        },
        {
            "id": "C_BALANCE",
            "type": "numeric",
            "field": "amount",
            "operator": "<=",
            "value_from": "sender_balance",
            "description": "Amount must not exceed sender available balance",
            "provenance": "explicit"
        },
        {
            "id": "C_MAX_AMOUNT",
            "type": "numeric",
            "field": "amount",
            "operator": "<=",
            "value": 50000000,
            "description": "Amount must not exceed 50,000,000 VND",
            "provenance": "explicit"
        },
        {
            "id": "C_OTP",
            "type": "boolean",
            "field": "otp_correct",
            "operator": "==",
            "value": True,
            "description": "OTP must be correct",
            "provenance": "explicit"
        }
    ],
    "behaviors": [
        {
            "id": "B_TRANSFER",
            "description": "Transfer money when all required conditions are satisfied",
            "when": "all_conditions_valid",
            "result": "success",
            "provenance": "explicit"
        },
        {
            "id": "B_REJECT",
            "description": "Reject transfer when a required condition fails",
            "when": "any_condition_invalid",
            "result": "rejected",
            "provenance": "explicit"
        }
    ],
    "side_effects": [
        {
            "id": "SE_DEBIT",
            "description": "Deduct amount from sender balance",
            "when": "success",
            "observable": "sender_balance_after == sender_balance_before - amount",
            "provenance": "explicit"
        },
        {
            "id": "SE_CREDIT",
            "description": "Credit amount to receiver balance",
            "when": "success",
            "observable": "receiver_balance_after == receiver_balance_before + amount",
            "provenance": "explicit"
        },
        {
            "id": "SE_RECORD",
            "description": "Create a transaction record",
            "when": "success",
            "observable": "transaction_record_created == true",
            "provenance": "explicit"
        }
    ],
    "failure_behaviors": [
        {
            "id": "FB_BALANCES",
            "description": "Both account balances remain unchanged after a rejected transfer",
            "observable": "both_balances_unchanged",
            "provenance": "explicit"
        }
    ],
    # Context values are test-environment data, not additional business rules.
    "test_context": {
        "sender_balance": 20000000,
        "receiver_balance": 5000000,
        "valid_otp": "123456",
        "invalid_otp": "999999",
        "sender_authenticated": True,
        "receiver_valid": True
    }
}


EXAMPLE_STRATEGY: Dict[str, Any] = {
    "strategies": [
        {"technique": "EP", "target": "amount"},
        {"technique": "BVA", "target": "amount"},
        {"technique": "DECISION_TABLE", "target": "transfer_conditions"},
        {"technique": "SIDE_EFFECT", "target": "transfer_effects"}
    ]
}


# ---------------------------------------------------------------------------
# Utilities
# ---------------------------------------------------------------------------

def get_context_value(ir: Dict[str, Any], key: str) -> Any:
    return ir.get("test_context", {}).get(key)


def get_numeric_constraints(ir: Dict[str, Any], field: str) -> List[Dict[str, Any]]:
    return [
        c for c in ir.get("constraints", [])
        if c.get("type") == "numeric" and c.get("field") == field
    ]


def resolve_constraint_limit(
    constraint: Dict[str, Any],
    ir: Dict[str, Any]
) -> Optional[float]:
    if "value" in constraint:
        return constraint["value"]
    if "value_from" in constraint:
        return get_context_value(ir, constraint["value_from"])
    return None


def evaluate_numeric_constraint(
    amount: float,
    constraint: Dict[str, Any],
    ir: Dict[str, Any]
) -> bool:
    limit = resolve_constraint_limit(constraint, ir)
    if limit is None:
        raise ValueError(
            f"Cannot resolve limit for constraint {constraint.get('id')}"
        )

    op = constraint["operator"]
    if op == ">":
        return amount > limit
    if op == ">=":
        return amount >= limit
    if op == "<":
        return amount < limit
    if op == "<=":
        return amount <= limit
    if op == "==":
        return amount == limit
    if op == "!=":
        return amount != limit
    raise ValueError(f"Unsupported numeric operator: {op}")


def amount_is_valid(amount: float, ir: Dict[str, Any]) -> bool:
    constraints = get_numeric_constraints(ir, "amount")
    return all(evaluate_numeric_constraint(amount, c, ir) for c in constraints)


def make_scenario(
    scenario_id: str,
    technique: str,
    description: str,
    test_data: Dict[str, Any],
    expected_outcome: str,
    source_ids: List[str],
    tags: Optional[List[str]] = None
) -> Dict[str, Any]:
    return {
        "id": scenario_id,
        "technique": technique,
        "description": description,
        "test_data": deepcopy(test_data),
        "expected_outcome": expected_outcome,
        "source_ids": source_ids,
        "tags": tags or []
    }


# ---------------------------------------------------------------------------
# Stage 3: Traditional Testing Engines
# ---------------------------------------------------------------------------

class EquivalencePartitioningEngine:
    """Creates representative values for valid and invalid numeric partitions."""

    def generate(self, ir: Dict[str, Any]) -> List[Dict[str, Any]]:
        amount_constraints = get_numeric_constraints(ir, "amount")
        if not amount_constraints:
            return []

        context = ir.get("test_context", {})
        sender_balance = context.get("sender_balance")
        max_amount = None

        for constraint in amount_constraints:
            if constraint.get("id") == "C_MAX_AMOUNT":
                max_amount = resolve_constraint_limit(constraint, ir)

        # The sample partitioning is based on the two upper bounds:
        # sender balance and transaction maximum.
        upper_limits = [v for v in (sender_balance, max_amount) if v is not None]
        valid_upper = min(upper_limits) if upper_limits else None

        values: List[Tuple[str, float, str]] = [
            ("EP-01", -1, "Negative amount belongs to an invalid partition"),
            ("EP-02", 0, "Zero amount belongs to an invalid partition")
        ]

        if valid_upper is not None and valid_upper >= 1:
            representative = valid_upper / 2
            if representative <= 0:
                representative = 1
            values.append(
                ("EP-03", representative,
                 "Positive amount within all upper bounds belongs to a valid partition")
            )

        # Create one representative above each upper bound. This can create
        # multiple scenarios because different constraints may be violated.
        for index, limit in enumerate(sorted(set(upper_limits)), start=1):
            values.append(
                (f"EP-{3 + index:02d}", limit + 1,
                 f"Amount exceeds upper boundary {limit}")
            )

        scenarios = []
        for sid, amount, description in values:
            scenarios.append(make_scenario(
                sid, "EP", description,
                {"amount": amount},
                "success" if amount_is_valid(amount, ir) else "rejected",
                [c["id"] for c in amount_constraints],
                ["numeric-input"]
            ))
        return scenarios


class BoundaryValueAnalysisEngine:
    """Generates boundary-1, boundary, boundary+1 for numeric constraints."""

    def generate(self, ir: Dict[str, Any]) -> List[Dict[str, Any]]:
        constraints = get_numeric_constraints(ir, "amount")
        scenarios: List[Dict[str, Any]] = []
        seen = set()
        counter = 1

        for constraint in constraints:
            boundary = resolve_constraint_limit(constraint, ir)
            if boundary is None:
                continue

            # VND is an integer unit in this example, hence +/- 1.
            for amount, position in [
                (boundary - 1, "just below"),
                (boundary, "at"),
                (boundary + 1, "just above")
            ]:
                key = (amount, constraint["id"])
                if key in seen:
                    continue
                seen.add(key)

                # Isolate the boundary under test. For the transaction maximum,
                # make the sender balance higher than that maximum; otherwise a
                # smaller balance would reject the value for a different reason.
                scenario_ir = deepcopy(ir)
                scenario_data = {"amount": amount}
                if constraint.get("id") == "C_MAX_AMOUNT":
                    scenario_ir.setdefault("test_context", {})["sender_balance"] = boundary + 1
                    scenario_data["sender_balance"] = boundary + 1
                scenarios.append(make_scenario(
                    f"BVA-{counter:02d}",
                    "BVA",
                    f"Amount is {position} {constraint['description']}",
                    scenario_data,
                    "success" if amount_is_valid(amount, scenario_ir) else "rejected",
                    [constraint["id"]],
                    ["boundary-value"]
                ))
                counter += 1

        return scenarios


class DecisionTableEngine:
    """
    Generates one scenario for the all-valid rule and one for each invalid
    condition. This is a compact Modified Condition/Decision Coverage-like
    baseline, not a full Cartesian product of every possible input.
    """

    def generate(self, ir: Dict[str, Any]) -> List[Dict[str, Any]]:
        context = ir.get("test_context", {})
        amount = min(
            context.get("sender_balance", 1000000),
            1000000,
            50000000
        )
        if amount <= 0:
            amount = 1

        base = {
            "amount": amount,
            "sender_authenticated": True,
            "receiver_valid": True,
            "otp": context.get("valid_otp", "123456"),
            "otp_correct": True
        }

        cases = [
            ("DT-01", "All transfer conditions are valid", {}, "success"),
            ("DT-02", "Sender is not authenticated",
             {"sender_authenticated": False}, "rejected"),
            ("DT-03", "Receiver account is invalid",
             {"receiver_valid": False}, "rejected"),
            ("DT-04", "OTP is incorrect",
             {"otp": context.get("invalid_otp", "999999"),
              "otp_correct": False}, "rejected")
        ]

        scenarios = []
        for sid, description, overrides, outcome in cases:
            data = deepcopy(base)
            data.update(overrides)
            scenarios.append(make_scenario(
                sid, "DECISION_TABLE", description, data, outcome,
                ["C_AUTH", "C_RECEIVER", "C_OTP", "B_TRANSFER", "B_REJECT"],
                ["condition-combination"]
            ))
        return scenarios


class SideEffectEngine:
    """Creates scenarios for observable effects on success and failure."""

    def generate(self, ir: Dict[str, Any]) -> List[Dict[str, Any]]:
        context = ir.get("test_context", {})
        sender_balance = context.get("sender_balance", 20000000)
        receiver_balance = context.get("receiver_balance", 5000000)
        amount = min(5000000, sender_balance)

        scenarios = [
            make_scenario(
                "SE-01", "SIDE_EFFECT",
                "Verify sender balance is deducted after successful transfer",
                {"amount": amount, "otp": context.get("valid_otp", "123456")},
                "verify_sender_balance_deduction",
                ["SE_DEBIT"],
                ["side-effect"]
            ),
            make_scenario(
                "SE-02", "SIDE_EFFECT",
                "Verify receiver balance is credited after successful transfer",
                {"amount": amount, "otp": context.get("valid_otp", "123456")},
                "verify_receiver_balance_credit",
                ["SE_CREDIT"],
                ["side-effect"]
            ),
            make_scenario(
                "SE-03", "SIDE_EFFECT",
                "Verify transaction record is created after successful transfer",
                {"amount": amount, "otp": context.get("valid_otp", "123456")},
                "verify_transaction_record_created",
                ["SE_RECORD"],
                ["side-effect"]
            ),
            make_scenario(
                "SE-04", "SIDE_EFFECT",
                "Verify balances remain unchanged after rejected transfer",
                {"amount": -1, "otp": context.get("valid_otp", "123456")},
                "verify_both_balances_unchanged",
                ["FB_BALANCES"],
                ["failure-side-effect"]
            )
        ]
        return scenarios


class TestingStrategyDispatcher:
    """Dispatches strategies to the corresponding testing engines."""

    def __init__(self) -> None:
        self.engines = {
            "EP": EquivalencePartitioningEngine(),
            "BVA": BoundaryValueAnalysisEngine(),
            "DECISION_TABLE": DecisionTableEngine(),
            "SIDE_EFFECT": SideEffectEngine()
        }

    def generate(
        self,
        ir: Dict[str, Any],
        strategy_spec: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        all_scenarios: List[Dict[str, Any]] = []
        for strategy in strategy_spec.get("strategies", []):
            technique = strategy["technique"].upper()
            engine = self.engines.get(technique)
            if engine is None:
                print(f"[WARN] No engine registered for technique: {technique}")
                continue
            all_scenarios.extend(engine.generate(ir))

        # Avoid duplicate scenario IDs if a strategy is accidentally repeated.
        unique: Dict[str, Dict[str, Any]] = {}
        for scenario in all_scenarios:
            unique[scenario["id"]] = scenario
        return list(unique.values())


# ---------------------------------------------------------------------------
# Stage 4: Test Case Refinement
# ---------------------------------------------------------------------------

class TestCaseRefiner:
    """
    Deterministic refinement baseline.

    In the full architecture, this class can be replaced or augmented by an
    AI Agent. The agent should only use facts supported by IR/scenario sources.
    """

    def refine(
        self,
        ir: Dict[str, Any],
        scenarios: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        context = ir.get("test_context", {})
        sender_balance = context.get("sender_balance")
        receiver_balance = context.get("receiver_balance")
        test_cases = []

        for index, scenario in enumerate(scenarios, start=1):
            data = deepcopy(scenario["test_data"])
            amount = data.get("amount")
            preconditions = []
            steps = [
                "Open the money transfer function",
                "Enter the receiver account",
                "Enter the transfer amount"
            ]

            if "sender_authenticated" in data:
                preconditions.append(
                    "Sender authentication state is configured as "
                    + str(data["sender_authenticated"])
                )
            else:
                preconditions.append("Sender is authenticated")

            if "receiver_valid" in data:
                preconditions.append(
                    "Receiver validity is configured as "
                    + str(data["receiver_valid"])
                )
            else:
                preconditions.append("Receiver account is valid")

            effective_sender_balance = data.get("sender_balance", sender_balance)
            if effective_sender_balance is not None:
                preconditions.append(
                    f"Sender available balance is {effective_sender_balance} VND"
                )
            if receiver_balance is not None:
                preconditions.append(
                    f"Receiver balance is {receiver_balance} VND"
                )

            if "otp" in data:
                otp = data["otp"]
            else:
                otp = context.get("valid_otp", "123456")
            steps.extend(["Enter OTP", "Submit transfer"])

            expected = self._build_expected_results(
                scenario, ir, amount, effective_sender_balance, receiver_balance
            )

            test_cases.append({
                "id": f"TC-{index:03d}",
                "title": scenario["description"],
                "technique": scenario["technique"],
                "source_scenario_id": scenario["id"],
                "source_requirement_ids": scenario["source_ids"],
                "preconditions": preconditions,
                "test_data": {
                    **data,
                    "otp": otp
                },
                "steps": steps,
                "expected_results": expected
            })

        return test_cases

    def _build_expected_results(
        self,
        scenario: Dict[str, Any],
        ir: Dict[str, Any],
        amount: Optional[float],
        sender_balance: Optional[float],
        receiver_balance: Optional[float]
    ) -> List[str]:
        outcome = scenario["expected_outcome"]

        if outcome == "success":
            results = ["Transfer is successful"]
            if amount is not None and sender_balance is not None:
                results.append(
                    f"Sender balance becomes {sender_balance - amount} VND"
                )
            if amount is not None and receiver_balance is not None:
                results.append(
                    f"Receiver balance becomes {receiver_balance + amount} VND"
                )
            if any(x.get("id") == "SE_RECORD" for x in ir.get("side_effects", [])):
                results.append("A transaction record is created")
            return results

        if outcome == "rejected":
            results = ["Transfer is rejected"]
            # Only assert unchanged balances if explicitly present in IR.
            if ir.get("failure_behaviors"):
                if sender_balance is not None:
                    results.append(
                        f"Sender balance remains {sender_balance} VND"
                    )
                if receiver_balance is not None:
                    results.append(
                        f"Receiver balance remains {receiver_balance} VND"
                    )
            return results

        if outcome == "verify_sender_balance_deduction":
            return [
                "Sender balance after transfer equals "
                "sender balance before transfer minus amount"
            ]
        if outcome == "verify_receiver_balance_credit":
            return [
                "Receiver balance after transfer equals "
                "receiver balance before transfer plus amount"
            ]
        if outcome == "verify_transaction_record_created":
            return ["A transaction record is created"]
        if outcome == "verify_both_balances_unchanged":
            return [
                "Sender balance remains unchanged",
                "Receiver balance remains unchanged"
            ]

        return ["Expected behavior requires manual refinement"]


# ---------------------------------------------------------------------------
# Stage 5: Rule-based Validation
# ---------------------------------------------------------------------------

class RuleBasedValidator:
    REQUIRED_FIELDS = {
        "id", "title", "technique", "preconditions",
        "test_data", "steps", "expected_results"
    }

    def validate(
        self,
        test_cases: List[Dict[str, Any]],
        ir: Dict[str, Any]
    ) -> Dict[str, Any]:
        results = []
        known_source_ids = {
            item.get("id")
            for section in ("constraints", "behaviors", "side_effects", "failure_behaviors")
            for item in ir.get(section, [])
        }

        for tc in test_cases:
            errors = []
            missing = self.REQUIRED_FIELDS - set(tc.keys())
            if missing:
                errors.append(f"Missing required fields: {sorted(missing)}")

            if not isinstance(tc.get("steps"), list) or not tc.get("steps"):
                errors.append("steps must be a non-empty list")

            if not isinstance(tc.get("expected_results"), list) or not tc.get("expected_results"):
                errors.append("expected_results must be a non-empty list")

            unknown_sources = set(tc.get("source_requirement_ids", [])) - known_source_ids
            if unknown_sources:
                errors.append(
                    f"Unknown requirement source IDs: {sorted(unknown_sources)}"
                )

            amount = tc.get("test_data", {}).get("amount")
            if amount is not None and not isinstance(amount, (int, float)):
                errors.append("test_data.amount must be numeric")

            results.append({
                "test_case_id": tc.get("id", "UNKNOWN"),
                "passed": len(errors) == 0,
                "errors": errors
            })

        all_passed = all(item["passed"] for item in results)
        return {
            "overall_status": "PASSED" if all_passed else "FAILED",
            "all_checks_passed": all_passed,
            "test_case_results": results
        }


# ---------------------------------------------------------------------------
# Pipeline orchestration
# ---------------------------------------------------------------------------

@dataclass
class GenerationOutput:
    generated_scenarios: List[Dict[str, Any]]
    functional_test_cases: List[Dict[str, Any]]
    validation_report: Dict[str, Any]


def generate_test_cases(
    ir: Dict[str, Any],
    strategy_spec: Dict[str, Any]
) -> GenerationOutput:
    # Stage 3
    dispatcher = TestingStrategyDispatcher()
    scenarios = dispatcher.generate(ir, strategy_spec)

    # Stage 4
    refiner = TestCaseRefiner()
    test_cases = refiner.refine(ir, scenarios)

    # Stage 5 - rule-based part
    validator = RuleBasedValidator()
    validation_report = validator.validate(test_cases, ir)

    return GenerationOutput(
        generated_scenarios=scenarios,
        functional_test_cases=test_cases,
        validation_report=validation_report
    )


def main() -> None:
    output = generate_test_cases(EXAMPLE_IR, EXAMPLE_STRATEGY)

    print("\n========== STAGE 3: GENERATED TEST SCENARIOS ==========")
    print(json.dumps(output.generated_scenarios, indent=2, ensure_ascii=False))

    print("\n========== STAGE 4: FUNCTIONAL TEST CASES ==========")
    print(json.dumps(output.functional_test_cases, indent=2, ensure_ascii=False))

    print("\n========== STAGE 5: VALIDATION REPORT ==========")
    print(json.dumps(output.validation_report, indent=2, ensure_ascii=False))

    with open("generated_test_cases.json", "w", encoding="utf-8") as file:
        json.dump(
            {
                "generated_scenarios": output.generated_scenarios,
                "functional_test_cases": output.functional_test_cases,
                "validation_report": output.validation_report
            },
            file,
            indent=2,
            ensure_ascii=False
        )

    print("\nSaved output to generated_test_cases.json")


if __name__ == "__main__":
    main()
