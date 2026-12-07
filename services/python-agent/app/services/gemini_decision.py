"""Build the Gemini wire schema while retaining the full Pydantic validator locally."""

from langchain_core.utils.json_schema import dereference_refs

_LOCAL_CONSTRAINTS = frozenset({
    # Bounded arrays can push Gemini's constrained decoder over its state limit.
    "minLength", "maxLength", "pattern", "minItems", "maxItems",
    "minProperties", "maxProperties", "minimum", "maximum",
    "exclusiveMinimum", "exclusiveMaximum", "default", "discriminator",
})


def gemini_tool_parameters(schema):
    def clean(value):
        if isinstance(value, list):
            return [clean(item) for item in value]
        if isinstance(value, dict):
            return {key: clean(item) for key, item in value.items() if key not in ('$defs', 'additionalProperties')}
        return value

    return clean(dereference_refs(schema))


def gemini_decision_schema(model, *, excluded_tools=()):
    schema = model.model_json_schema(by_alias=True)
    properties = schema["properties"]
    if excluded_tools:
        definitions = schema.pop("$defs")
        branches = next(item["oneOf"] for item in properties["tool_call"]["anyOf"] if "oneOf" in item)
        allowed = []
        for branch in branches:
            definition = definitions[branch["$ref"].rsplit("/", 1)[-1]]
            if definition["properties"]["name"]["const"] not in excluded_tools:
                allowed.append(branch)
        properties["tool_call"] = {"anyOf": [*allowed, {"type": "null"}]}

        reachable = {}

        def visit(value):
            if isinstance(value, list):
                for item in value:
                    visit(item)
            elif isinstance(value, dict):
                if ref := value.get("$ref"):
                    name = ref.rsplit("/", 1)[-1]
                    if name not in reachable:
                        reachable[name] = definitions[name]
                        visit(reachable[name])
                for item in value.values():
                    visit(item)

        visit(schema)
        schema["$defs"] = reachable

    def strip_constraints(value):
        if isinstance(value, list):
            for item in value:
                strip_constraints(item)
        elif isinstance(value, dict):
            for key in _LOCAL_CONSTRAINTS.intersection(value):
                del value[key]
            for item in value.values():
                strip_constraints(item)

    strip_constraints(schema)
    # The live gate must see every control before reply. All fields have explicit
    # empty/default forms in the prompt, with complete validation on the server.
    schema["required"] = list(properties)
    schema["propertyOrdering"] = list(properties)
    return schema
