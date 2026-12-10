
import os
import json
from crewai import LLM

from dotenv import load_dotenv

# =========================================================
# 1. LLM CONFIGURATION
# =========================================================
load_dotenv()

openai_api_key = os.getenv("OPENAI_API_KEY")
openai_model = os.getenv("GPT_MODEL")
openai_baseurl = os.getenv("OPENAI_API_BASE")

llm = LLM(
    model=openai_model,
    api_key=openai_api_key,
    base_url=openai_baseurl
)


# =========================================================
# 2. CONSTRAINT SCHEMA (EXPECTED OUTPUT FROM AGENT)
# =========================================================

CONSTRAINTS_SCHEMA = """
{
  "original_requirement": "...",
  "constraints": [
    {
      "constraint_id": "C-001",
      "field": "age",
      "description": "Age must be at least 18",
      "data_type": "integer",
      "domain": {
        "type": "range",
        "lower_bound": {
          "value": 18,
          "inclusive": true
        },
        "upper_bound": null
      },
      "testing": {
        "applicable_techniques": ["EVP", "BVA"]
      }
    }
  ]
}
"""


# =========================================================
# 3. TEST CASE GENERATION
# =========================================================

class TestCaseGeneration:

    def __init__(self, requirement: str, testing_type: str = "AUTO"):

        self.requirement = requirement
        self.testing_type = testing_type.upper()

        self.constraints = []
        self.test_cases = []

        self.test_case_counter = 1


    # =====================================================
    # 3.1 EXTRACT CONSTRAINTS USING LLM
    # =====================================================

    def get_constraints_from_requirement(self):

        prompt = f"""
You are a software testing requirement analysis agent.

Your task is to extract all explicit constraints from the
following natural language requirement.

REQUIREMENT:
{self.requirement}

OUTPUT FORMAT:
Return ONLY a valid JSON object following this structure:

{CONSTRAINTS_SCHEMA}

STRICT RULES:

1. ATOMIC CONSTRAINTS:
   - Each constraint must represent exactly ONE condition
     applied to ONE field.
   - If one field has multiple independent conditions,
     split them into separate constraints.
   - If multiple fields are involved, create separate
     constraints for each field.

2. NO HALLUCINATION:
   - Only extract conditions explicitly stated or
     unambiguously implied by the requirement.
   - NEVER invent additional constraints.
   - Do not assume default minimums, maximums,
     formats, or allowed values.
   - If a boundary is not specified, use null.
   - Do not invent validation rules.

3. DOMAIN:
   - Use "range" for numeric ranges.
   - Use "allowed_values" for explicitly listed values.
   - Use "length_range" for string length constraints.
   - Use "pattern" only when a format/pattern is
     explicitly specified.
   - Do not invent a domain type.

4. BOUNDARIES:
   - Extract the exact boundary values.
   - inclusive = true for >= or <=.
   - inclusive = false for > or <.
   - Use null for an unspecified boundary.

5. TESTING TECHNIQUES:
   - applicable_techniques can only be:
     [],
     ["EVP"],
     ["BVA"],
     ["EVP", "BVA"].
   - Select EVP when the condition can be divided
     into equivalence partitions.
   - Select BVA when the condition has meaningful
     boundaries.
   - Select both when both techniques are applicable.
   - Do not select techniques if the constraint
     cannot be tested using EVP or BVA.

6. DATA TYPE:
   - Use integer, float, string, date, or boolean.
   - Do not guess when the data type is unclear.

7. Return JSON only. No Markdown or explanation.
"""

        response = llm.call(prompt)

        # Parse JSON returned by LLM
        if isinstance(response, str):
            content = response
        else:
            content = str(response)

        # Handle possible Markdown code fences
        content = content.strip()

        if content.startswith("```"):
            content = content.split("\n", 1)[1]
            content = content.rsplit("```", 1)[0]

        result = json.loads(content)

        self.constraints = result.get("constraints", [])

        return result


    # =====================================================
    # 3.2 HELPER FUNCTIONS
    # =====================================================

    def is_valid(self, value, domain, domain_type):

        if domain_type == "range":

            lower = domain.get("lower_bound")
            upper = domain.get("upper_bound")

            if lower is not None:
                if lower["inclusive"]:
                    if value < lower["value"]:
                        return False
                else:
                    if value <= lower["value"]:
                        return False

            if upper is not None:
                if upper["inclusive"]:
                    if value > upper["value"]:
                        return False
                else:
                    if value >= upper["value"]:
                        return False

            return True

        elif domain_type == "length_range":

            length = len(value)

            lower = domain.get("lower_bound")
            upper = domain.get("upper_bound")

            if lower is not None:
                if lower["inclusive"]:
                    if length < lower["value"]:
                        return False
                else:
                    if length <= lower["value"]:
                        return False

            if upper is not None:
                if upper["inclusive"]:
                    if length > upper["value"]:
                        return False
                else:
                    if length >= upper["value"]:
                        return False

            return True

        elif domain_type == "allowed_values":

            return value in domain["values"]

        return None


    def create_test_case(
        self,
        constraint,
        value,
        technique,
        expected
    ):

        test_case = {
            "test_case_id": f"TC-{self.test_case_counter:03d}",

            "constraint_id": constraint["constraint_id"],

            "technique": technique,

            "test_target": {
                "field": constraint["field"],
                "description": constraint.get("description", "")
            },

            "input": {
                "value": value,
                "data_type": constraint["data_type"]
            },

            "expected_output": {
                "status": "Valid" if expected else "Invalid"
            }
        }

        self.test_cases.append(test_case)

        self.test_case_counter += 1


    # =====================================================
    # 3.3 BOUNDARY VALUE ANALYSIS
    # =====================================================

    def generate_bva(self, constraint):

        domain = constraint["domain"]
        domain_type = domain["type"]

        if domain_type not in ["range", "length_range"]:
            return

        lower = domain.get("lower_bound")
        upper = domain.get("upper_bound")

        step = domain.get("step", 1)

        candidates = []

        if lower is not None:

            boundary = lower["value"]

            if lower["inclusive"]:
                candidates.extend([
                    boundary - step,
                    boundary,
                    boundary + step
                ])

            else:
                candidates.extend([
                    boundary - step,
                    boundary,
                    boundary + step
                ])

        if upper is not None:

            boundary = upper["value"]

            candidates.extend([
                boundary - step,
                boundary,
                boundary + step
            ])

        # Remove duplicate values
        candidates = list(dict.fromkeys(candidates))

        for value in candidates:

            if domain_type == "length_range":

                # Generate a string with the required length
                if value < 0:
                    continue

                test_input = "a" * value

            else:
                test_input = value

            expected = self.is_valid(
                test_input,
                domain,
                domain_type
            )

            if expected is None:
                continue

            self.create_test_case(
                constraint,
                test_input,
                "BVA",
                expected
            )


    # =====================================================
    # 3.4 EQUIVALENCE PARTITIONING
    # =====================================================

    def generate_evp(self, constraint):

        domain = constraint["domain"]
        domain_type = domain["type"]

        candidates = []

        if domain_type == "range":

            lower = domain.get("lower_bound")
            upper = domain.get("upper_bound")

            step = domain.get("step", 1)

            # Invalid partition: below lower boundary
            if lower is not None:
                candidates.append(
                    lower["value"] - step
                )

            # Valid partition: inside the range
            if lower is not None and upper is not None:

                low = lower["value"]
                high = upper["value"]

                if not lower["inclusive"]:
                    low += step

                if not upper["inclusive"]:
                    high -= step

                if low <= high:
                    candidates.append((low + high) / 2)

            elif lower is not None:
                candidates.append(
                    lower["value"] + step
                )

            elif upper is not None:
                candidates.append(
                    upper["value"] - step
                )

            # Invalid partition: above upper boundary
            if upper is not None:
                candidates.append(
                    upper["value"] + step
                )

        elif domain_type == "length_range":

            lower = domain.get("lower_bound")
            upper = domain.get("upper_bound")

            step = domain.get("step", 1)

            if lower is not None:
                candidates.append(
                    lower["value"] - step
                )

            if lower is not None and upper is not None:

                low = lower["value"]
                high = upper["value"]

                if not lower["inclusive"]:
                    low += step

                if not upper["inclusive"]:
                    high -= step

                if low <= high:
                    candidates.append((low + high) // 2)

            elif lower is not None:
                candidates.append(lower["value"] + step)

            elif upper is not None:
                candidates.append(upper["value"] - step)

            if upper is not None:
                candidates.append(upper["value"] + step)

            candidates = [
                "a" * value
                for value in candidates
                if value >= 0
            ]

        elif domain_type == "allowed_values":

            candidates.extend(domain["values"])

        else:
            return

        # Remove duplicate values
        candidates = list(dict.fromkeys(candidates))

        for value in candidates:

            expected = self.is_valid(
                value,
                domain,
                domain_type
            )

            if expected is None:
                continue

            self.create_test_case(
                constraint,
                value,
                "EVP",
                expected
            )


    # =====================================================
    # 3.5 GENERATE TEST CASES
    # =====================================================

    def generate_test_case(self):

        self.test_cases = []
        self.test_case_counter = 1

        for constraint in self.constraints:

            techniques = constraint.get(
                "testing", {}
            ).get("applicable_techniques", [])

            # Use selected technique if explicitly provided
            if self.testing_type == "EVP":
                techniques = [
                    t for t in techniques if t == "EVP"
                ]

            elif self.testing_type == "BVA":
                techniques = [
                    t for t in techniques if t == "BVA"
                ]

            elif self.testing_type != "AUTO":
                raise ValueError(
                    "testing_type must be AUTO, EVP or BVA"
                )

            # Generate based on applicable techniques
            for technique in techniques:

                if technique == "EVP":
                    self.generate_evp(constraint)

                elif technique == "BVA":
                    self.generate_bva(constraint)

        return self.test_cases


    # =====================================================
    # 3.6 PRINT JSON RESULT
    # =====================================================

    def print_test_cases(self):

        result = {
            "test_cases": self.test_cases
        }

        print(
            json.dumps(
                result,
                indent=4,
                ensure_ascii=False
            )
        )


    # =====================================================
    # 3.7 RUN PIPELINE
    # =====================================================

    def run(self):

        print("Extracting constraints...")

        constraint_result = (
            self.get_constraints_from_requirement()
        )

        print("\nExtracted Constraints:")
        print(
            json.dumps(
                constraint_result,
                indent=4,
                ensure_ascii=False
            )
        )

        print("\nGenerating functional test cases...")

        self.generate_test_case()

        print("\nFunctional Test Cases:")
        self.print_test_cases()


# =========================================================
# 4. EXECUTION
# =========================================================

if __name__ == "__main__":

    requirement = (
        "The user's age must be between 18 and 60."
    )

    generator = TestCaseGeneration(
        requirement=requirement,
        testing_type="AUTO"
    )

    generator.run()
