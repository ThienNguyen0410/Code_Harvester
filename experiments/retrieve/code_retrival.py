import ast
import json
import os
import sys
import textwrap
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

PROJECT_ROOT = Path(__file__).resolve().parents[2]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from crewai import LLM
from dotenv import load_dotenv

from agents.RD_Agent.RD_Agent import RD_Agent, strip_markdown_code_fence
from code_split import extract_all_functions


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

CODE_LIB_PATH = PROJECT_ROOT / "code_lib.py"

MATCHING_SCHEMA = {
    "matches": [
        {
            "requirement_id": "",
            "indices": [0],
            "reason": ""
        }
    ]
}


def annotation_to_string(annotation: Optional[ast.expr]) -> str:
    if annotation is None:
        return "Any"

    try:
        return ast.unparse(annotation)
    except Exception:
        return "Any"


def build_parameters(arguments: ast.arguments) -> List[Dict[str, str]]:
    parameters: List[Dict[str, str]] = []

    for argument in arguments.posonlyargs:
        parameters.append({
            "name": argument.arg,
            "type": annotation_to_string(argument.annotation)
        })

    for argument in arguments.args:
        parameters.append({
            "name": argument.arg,
            "type": annotation_to_string(argument.annotation)
        })

    if arguments.vararg is not None:
        parameters.append({
            "name": arguments.vararg.arg,
            "type": annotation_to_string(arguments.vararg.annotation)
        })

    for argument in arguments.kwonlyargs:
        parameters.append({
            "name": argument.arg,
            "type": annotation_to_string(argument.annotation)
        })

    if arguments.kwarg is not None:
        parameters.append({
            "name": arguments.kwarg.arg,
            "type": annotation_to_string(arguments.kwarg.annotation)
        })

    return parameters


def build_code_record(index: int, function_code: str) -> Dict[str, Any]:
    body = textwrap.dedent(function_code).strip()
    tree = ast.parse(body)

    function_node = next(
        (
            node
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        ),
        None
    )

    if function_node is None:
        raise ValueError(f"Cannot find a function definition at index {index}.")

    return {
        "index": index,
        "signature": function_node.name,
        "parameters": build_parameters(function_node.args),
        "body": body
    }


class SignatureMatchingAgent:
    def __init__(self, llm_instance: Optional[LLM] = None):
        self.llm = llm_instance or llm

    def match(
        self,
        sub_requirements: List[Dict[str, Any]],
        code_index: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        if not sub_requirements or not code_index:
            return []

        requirement_payload = [
            {
                "id": item.get("id", ""),
                "content": item.get("content", "")
            }
            for item in sub_requirements
        ]

        catalog = [
            {
                "index": record["index"],
                "signature": record["signature"],
                "parameters": record["parameters"]
            }
            for record in code_index
        ]

        prompt = f"""
        You are a Signature Matching Agent.

        Your task is to match every sub-requirement with the Python
        functions whose signatures are most similar.

        SUB_REQUIREMENTS:
        {json.dumps(requirement_payload, indent=4, ensure_ascii=False)}

        AVAILABLE_FUNCTIONS:
        {json.dumps(catalog, ensure_ascii=False, separators=(",", ":"))}

        OUTPUT_SCHEMA:
        {json.dumps(MATCHING_SCHEMA, indent=4)}

        MATCHING_RULES:
        1. Evaluate every sub-requirement independently.
        2. Consider the function name, parameter names, parameter
        types, and the behavior implied by the sub-requirement.
        3. Return every function that is a good match, ordered from
        most similar to least similar.
        4. Return at most 5 matched indices per sub-requirement.
        5. Return an empty indices list when no function matches.
        6. Use only indices listed in AVAILABLE_FUNCTIONS.
        7. Include exactly one entry in matches for every
        sub-requirement.
        8. Provide a short reason for each match.
        9. Return ONLY a valid JSON object.
        10. Do not include Markdown code blocks or explanations.
        """

        response_text = self.llm.call(prompt)

        return self.validate_response(
            response_text,
            requirement_payload,
            code_index
        )

    def validate_response(
        self,
        response_text: str,
        sub_requirements: List[Dict[str, Any]],
        code_index: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        if not isinstance(response_text, str) or not response_text.strip():
            raise ValueError("Matching agent returned an empty response.")

        response_text = strip_markdown_code_fence(response_text.strip())

        try:
            payload = json.loads(response_text)
        except json.JSONDecodeError as error:
            raise ValueError(
                f"Matching agent returned invalid JSON: {error}\n"
                f"Response:\n{response_text}"
            )

        if not isinstance(payload, dict):
            raise TypeError("The matching response must be a JSON object.")

        matches = payload.get("matches")

        if not isinstance(matches, list):
            raise ValueError("Missing or invalid matches in the response.")

        valid_ids = {
            str(item.get("id", "")).strip()
            for item in sub_requirements
        }
        valid_indices = {record["index"] for record in code_index}

        validated_matches: Dict[str, Dict[str, Any]] = {}

        for item in matches:
            if not isinstance(item, dict):
                continue

            requirement_id = str(item.get("requirement_id", "")).strip()

            if requirement_id not in valid_ids:
                continue

            indices = item.get("indices", [])

            if not isinstance(indices, list):
                indices = [indices]

            cleaned_indices: List[int] = []

            for index in indices:
                try:
                    index_value = int(index)
                except (TypeError, ValueError):
                    continue

                if (
                    index_value in valid_indices
                    and index_value not in cleaned_indices
                ):
                    cleaned_indices.append(index_value)

            reason = item.get("reason", "")

            validated_matches[requirement_id] = {
                "requirement_id": requirement_id,
                "indices": cleaned_indices,
                "reason": str(reason) if reason else ""
            }

        ordered_matches: List[Dict[str, Any]] = []

        for item in sub_requirements:
            requirement_id = str(item.get("id", "")).strip()

            ordered_matches.append(
                validated_matches.get(
                    requirement_id,
                    {
                        "requirement_id": requirement_id,
                        "indices": [],
                        "reason": ""
                    }
                )
            )

        return ordered_matches

    def output(
        self,
        sub_requirements: List[Dict[str, Any]],
        code_index: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        return self.match(sub_requirements, code_index)


class Retrieval:
    def __init__(self, code_path: Union[str, Path] = CODE_LIB_PATH):
        self.code_path = Path(code_path)

        if not self.code_path.exists():
            raise FileNotFoundError(f"Code file not found: {self.code_path}")

        self.code_index = self.build_code_index()
        self.matching_agent = SignatureMatchingAgent(llm)

    def build_code_index(self) -> List[Dict[str, Any]]:
        functions = extract_all_functions(str(self.code_path))

        return [
            build_code_record(index, function_code)
            for index, function_code in enumerate(functions)
        ]

    def find_Code(self, requirement: str) -> List[int]:
        if not isinstance(requirement, str) or not requirement.strip():
            raise ValueError("Requirement cannot be empty.")

        decomposition = RD_Agent(requirement).output()
        sub_requirements = decomposition.get("Sub_requirements_list", [])

        if not sub_requirements:
            print("No sub-requirements were generated.")
            return []

        matches = self.matching_agent.output(
            sub_requirements,
            self.code_index
        )

        matched_indices: List[int] = []

        for match in matches:
            for index in match["indices"]:
                if index not in matched_indices:
                    matched_indices.append(index)

        self.print_results(matches, matched_indices)

        return matched_indices

    def print_results(
        self,
        matches: List[Dict[str, Any]],
        matched_indices: List[int]
    ) -> None:
        records_by_index = {
            record["index"]: record
            for record in self.code_index
        }

        print("\n===== SUB-REQUIREMENT MATCHES =====")

        for match in matches:
            print(
                f"{match['requirement_id']}: "
                f"{match['indices']}"
            )

            if match.get("reason"):
                print(f"  Reason: {match['reason']}")

        print("\n===== RETRIEVED CODE =====")

        if not matched_indices:
            print("No matching code found.")
            return

        for index in matched_indices:
            record = records_by_index[index]

            print(
                f"\n--- Index: {record['index']} | "
                f"Signature: {record['signature']} ---"
            )
            print("Parameters:")

            if record["parameters"]:
                for parameter in record["parameters"]:
                    print(
                        f"  - {parameter['name']}: "
                        f"{parameter['type']}"
                    )
            else:
                print("  (none)")

            print("\nBody:")
            print(record["body"])


if __name__ == "__main__":
    user_requirement = input("Please enter your requirement: ").strip()

    retrieval = Retrieval()
    result_indices = retrieval.find_Code(user_requirement)

    print(f"\nMatched indices: {result_indices}")
