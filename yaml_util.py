# Google gemini coded yaml config mgmt utility per my instructions:
import types
from dataclasses import MISSING, fields, is_dataclass
from typing import TYPE_CHECKING, Any, TypeVar, Union, get_args, get_origin

from ruamel.yaml.comments import CommentedMap, CommentedSeq

if TYPE_CHECKING:
    from _typeshed import DataclassInstance
T = TypeVar("T", bound="DataclassInstance")

UNION_TYPES = (
    Union,
    getattr(types, "UnionType", Union),
)  # Supports both Union[A, B] and A | B


def _resolve_target_dataclass(
    field_type: Any, raw_val: Any, discriminator: str = "type"
) -> Any:
    """Resolves a single dataclass or picks the matching variant from a tagged Union."""
    if is_dataclass(field_type):
        return field_type

    if get_origin(field_type) in UNION_TYPES:
        # Filter out NoneType (handles Optional[Union[A, B]])
        variants = [a for a in get_args(field_type) if a is not type(None)]
        if len(variants) == 1 and is_dataclass(variants[0]):
            return variants[0]

        # Match the YAML dict's discriminator value against each dataclass's default
        if isinstance(raw_val, dict) and discriminator in raw_val:
            tag_value = raw_val[discriminator]
            for variant in variants:
                if is_dataclass(variant):
                    for f in fields(variant):
                        if f.name == discriminator and f.default == tag_value:
                            return variant
            raise ValueError(
                f"Unknown union tag '{discriminator}: {tag_value}' for {field_type}"
            )

    return None


def load_dataclass(  # noqa: PLR0912
    cls: type[T], data: dict[str, Any] | None, discriminator: str = "type"
) -> T:
    """Recursively maps a ruamel CommentedMap into nested dataclasses,
    supporting tagged unions."""
    if data is None:
        data = {}

    kwargs = {}
    for f in fields(cls):
        if f.name not in data or data[f.name] is None:
            if f.default is not MISSING:
                kwargs[f.name] = f.default
            elif f.default_factory is not MISSING:
                kwargs[f.name] = f.default_factory()
            else:
                kwargs[f.name] = None
            continue

        val = data[f.name]
        origin = get_origin(f.type)

        # 1. List of dataclasses or list of tagged unions (e.g., list[StepA | StepB])
        if origin is list and isinstance(val, list):
            item_type = get_args(f.type)[0]
            loaded_list = []
            for item in val:
                target_cls = _resolve_target_dataclass(item_type, item, discriminator)
                if target_cls and isinstance(item, dict):
                    loaded_list.append(load_dataclass(target_cls, item, discriminator))
                else:
                    loaded_list.append(item)
            kwargs[f.name] = loaded_list

        # 2. Single nested dataclass or tagged union (e.g., StorageA | StorageB)
        elif isinstance(val, dict):
            target_cls = _resolve_target_dataclass(f.type, val, discriminator)
            if target_cls:
                kwargs[f.name] = load_dataclass(target_cls, val, discriminator)
            else:
                kwargs[f.name] = val

        # 3. Primitives
        else:
            kwargs[f.name] = val

    return cls(**kwargs)


def sync_to_map(obj: Any, raw_map: CommentedMap | None) -> CommentedMap:
    """Recursively updates a CommentedMap in-place, creating one if raw_map is None."""
    if raw_map is None:
        raw_map = CommentedMap()

    valid_keys = {f.name for f in fields(obj)}

    for existing_key in list(raw_map.keys()):
        if existing_key not in valid_keys:
            del raw_map[existing_key]

    for f in fields(obj):
        val = getattr(obj, f.name)

        if is_dataclass(val):
            if f.name not in raw_map or not isinstance(raw_map[f.name], dict):
                raw_map[f.name] = CommentedMap()
            sync_to_map(val, raw_map[f.name])

        elif isinstance(val, list) and val and is_dataclass(val):
            if f.name not in raw_map or not isinstance(raw_map[f.name], list):
                raw_map[f.name] = CommentedSeq()
            seq = raw_map[f.name]

            for i, item in enumerate(val):
                if i < len(seq) and isinstance(seq[i], dict):
                    sync_to_map(item, seq[i])
                else:
                    new_item = CommentedMap()
                    sync_to_map(item, new_item)
                    seq.append(new_item)

            del seq[len(val) :]

        else:
            raw_map[f.name] = val

    return raw_map
