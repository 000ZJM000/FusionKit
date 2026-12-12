"""Portable preferences and geometry recipes saved inside the document."""
from dataclasses import asdict, fields
import json
from pathlib import Path
from .lib.engine import Config, Region, Scene

ATTRIBUTE_GROUP = "LighteningLattice"
ATTRIBUTE_NAME = "recipe_v1"
SETTINGS = Path(__file__).resolve().parent / ".user" / "settings.json"
ERROR_LOG = Path(__file__).resolve().parent / ".user" / "last-error.log"
_MAX_ATTRIBUTE_BYTES = 1_800_000


def config_from_dict(data):
    if not isinstance(data, dict):
        raise ValueError("The settings file must contain a JSON object.")
    known = {f.name for f in fields(Config)}
    base = asdict(Config())
    for key, value in data.items():
        if key not in known:
            continue
        default = base[key]
        if isinstance(default, bool):
            if not isinstance(value, bool):
                raise ValueError(f"{key} must be a Boolean.")
        elif isinstance(default, int):
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"{key} must be an integer.")
        elif isinstance(default, float):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{key} must be a number.")
        elif not isinstance(value, str):
            raise ValueError(f"{key} must be text.")
        base[key] = value
    config = Config(**base)
    config.validate()
    return config


def load_settings():
    try:
        return config_from_dict(json.loads(SETTINGS.read_text(encoding="utf-8"))["config"])
    except (OSError, ValueError, TypeError, KeyError):
        return Config()


def save_settings(config):
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    temporary = SETTINGS.with_suffix(".tmp")
    temporary.write_text(json.dumps({"schema": 1, "config": asdict(config)},
                                    ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(SETTINGS)


def write_error_log(text):
    try:
        ERROR_LOG.parent.mkdir(parents=True, exist_ok=True)
        ERROR_LOG.write_text(str(text), encoding="utf-8")
    except OSError:
        pass


def save_preset(path, config):
    Path(path).write_text(json.dumps({"schema": 1, "config": asdict(config)},
                                    ensure_ascii=False, indent=2), encoding="utf-8")


def load_preset(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("schema") != 1:
        raise ValueError("Unsupported preset format version.")
    return config_from_dict(data["config"])


def scene_from_dict(data):
    data = dict(data)
    data["face"] = Region(**data["face"])
    data["avoids"] = [Region(**region) for region in data.get("avoids", [])]
    data.setdefault("dividers", [])
    return Scene(**data)


def recipe_from_sketch(sketch):
    attribute = sketch.attributes.itemByName(ATTRIBUTE_GROUP, ATTRIBUTE_NAME)
    if not attribute:
        raise ValueError("This sketch has no lattice settings. Select a sketch created by Lightening Lattice.")
    data = json.loads(attribute.value)
    if data.get("schema") != 1:
        raise ValueError("Unsupported sketch settings version.")
    return data


def attach_recipe(sketch, face, config, scene, selections):
    sources = {}
    for key, entities in selections.items():
        values = []
        for entity in entities:
            try:
                values.append(entity.entityToken)
            except (AttributeError, RuntimeError):
                values.append(None)
        sources[key] = values
    recipe = {"schema": 1, "config": asdict(config), "face_token": face.entityToken,
              "sources": sources, "scene_snapshot": asdict(scene)}
    payload = json.dumps(recipe, ensure_ascii=False)
    if len(payload.encode("utf-8")) > _MAX_ATTRIBUTE_BYTES:
        recipe.pop("scene_snapshot", None)
        payload = json.dumps(recipe, ensure_ascii=False)
    if len(payload.encode("utf-8")) > _MAX_ATTRIBUTE_BYTES:
        return
    try:
        sketch.attributes.add(ATTRIBUTE_GROUP, ATTRIBUTE_NAME, payload)
    except RuntimeError:
        pass
