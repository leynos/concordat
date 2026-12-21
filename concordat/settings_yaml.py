"""Create an independent YAML codec per configuration operation."""

from ruamel.yaml import YAML


def settings_yaml(*, headline: bool = False) -> YAML:
    """Keep headline ordering and the existing safe estate serialization."""
    codec = YAML(typ="rt" if headline else "safe")
    codec.default_flow_style = False
    if not headline:
        codec.explicit_start = False
        codec.explicit_end = False
        codec.indent(mapping=2, sequence=4, offset=2)
        codec.sort_base_mapping_type_on_output = False
    return codec
