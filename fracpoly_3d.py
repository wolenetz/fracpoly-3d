# create a 3D part with a fractional polygonal web

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import build123d as bd
from ocp_vscode import show  # For rapid debugging for now
from ruamel.yaml import YAML, CommentedMap

import yaml_util


@dataclass
class RectangleBounds:
    width: float = 140
    height: float = 140 * 3.0 / 4  # nostalgia: apple ][ physical screen aspect ratio
    type: Literal["rectangle"] = "rectangle"


@dataclass
class EllipseBounds:  # TODO impl
    majorAxis: float = 140
    minorAxis: float = 140 * 3.0 / 4  # nostalgia: apple ][ physical screen aspect ratio
    type: Literal["ellipse"] = "ellipse"


BoundsMode = RectangleBounds | EllipseBounds

# TODO impl bounce
BoundaryBehavior = Literal["clip", "modwrap", "bounce", "none"]


@dataclass
class PolyConfig:
    name: str = "default"
    boundsMode: BoundsMode = field(default_factory=RectangleBounds)
    boundaryBehavior: BoundaryBehavior = "modwrap"
    includeFrame: bool = True
    frameThickness: float = 2.0
    lineThickness: float = 0.8
    modelHeight: float = 3.0
    polySides: float = 12.05
    polyRadius: float = 150
    maxPoints: int = 400
    epsilon: float = math.pi / 1000  # tolerance for "returned to start" detection


def load_or_create_config(config_path: Path) -> tuple[PolyConfig, CommentedMap]:
    yaml = YAML()
    yaml.indent(mapping=2, sequence=4, offset=2)

    if not config_path.exists():
        # 1. Instantiate default config
        default_cfg = PolyConfig()
        raw_map = yaml_util.sync_to_map(default_cfg, CommentedMap())

        # Optional: Add top-level header comments to the generated file
        raw_map.yaml_set_start_comment("Auto-generated default configuration")
        raw_map.yaml_set_comment_before_after_key(
            "boundsMode", before="\nBoundary type (rectangle, ellipse, ...)"
        )
        raw_map.yaml_set_comment_before_after_key(
            "maxPoints",
            before="\n3d model generation (OCP engine) slows as this increases",
        )

        # 2. Write to disk
        config_path.parent.mkdir(parents=True, exist_ok=True)
        with config_path.open("w", encoding="utf-8") as f:
            yaml.dump(raw_map, f)

        return default_cfg, raw_map

    # Load existing file
    with config_path.open("r", encoding="utf-8") as f:
        raw_map = yaml.load(f) or CommentedMap()

    return yaml_util.load_dataclass(PolyConfig, raw_map), raw_map


# Generate the points for the line segments
def genPoints2D(cfg: PolyConfig) -> list[tuple[float, float]]:
    # TODO: handle ellipse, etc
    if not isinstance(cfg.boundsMode, RectangleBounds):
        raise NotImplementedError(f"Bounds mode {cfg.boundsMode} not implemented yet")
    modelX = cfg.boundsMode.width
    modelY = cfg.boundsMode.height
    maxPoints = cfg.maxPoints
    polySides = cfg.polySides
    polyRadius = cfg.polyRadius
    boundaryBehavior = cfg.boundaryBehavior
    epsilon = cfg.epsilon

    angle = 0.0
    twoPi = 2 * math.pi
    increment = twoPi / polySides
    polyPoints = []
    count = 0

    while count < maxPoints:
        count += 1
        x = (modelX / 2.0) + polyRadius * math.cos(angle)
        y = (modelY / 2.0) + polyRadius * math.sin(angle)
        if boundaryBehavior == "modwrap":
            # Silly, but this was my applesoft logic... :)
            while x < 0:
                x += modelX
            while x > modelX:
                x -= modelX
            while y < 0:
                y += modelY
            while y > modelY:
                y -= modelY
        polyPoints.append([x, y])
        angle += increment
        if angle > twoPi:
            angle -= twoPi
        # if angle returns to start, stop generating before reaching maxPoints.
        if angle < epsilon or twoPi - angle < epsilon:
            print(
                f"Angle returned close enough to start: {angle}, "
                "stopping point generation after one more."
            )
            # do one last point generation to get that closing line done.
            count = maxPoints - 1
    return polyPoints


# Generate the model from the given sequence of points
def genModel(cfg: PolyConfig, polyPoints: list[tuple[float, float]]) -> bd.Part:
    # TODO: handle ellipse, etc
    if not isinstance(cfg.boundsMode, RectangleBounds):
        raise NotImplementedError(f"Bounds mode {cfg.boundsMode} not implemented yet")
    modelX = cfg.boundsMode.width
    modelY = cfg.boundsMode.height
    modelZ = cfg.modelHeight
    frameThickness = cfg.frameThickness
    polyLineThicknessXY = cfg.lineThickness

    with bd.BuildPart() as builder:
        polyPlane = bd.Plane.XY

        # The web
        with bd.BuildSketch(polyPlane) as polySk:
            # Unlike "simple" hplot drawing 2d lines between points, here we need to
            # make extrudable rectangles.
            r = polyLineThicknessXY / 2
            faces = []
            for p1, p2 in zip(polyPoints, polyPoints[1:], strict=False):
                v1, v2 = bd.Vector(p1), bd.Vector(p2)
                diff = v2 - v1
                if diff.length < 1e-6:
                    continue

                unit = diff.normalized()
                perp = bd.Vector(-unit.Y, unit.X) * r

                with bd.BuildLine(mode=bd.Mode.PRIVATE) as seg_line:
                    bd.Line(v1 + perp, v2 + perp)
                    bd.ThreePointArc(v2 + perp, v2 + unit * r, v2 - perp)
                    bd.Line(v2 - perp, v1 - perp)
                    bd.ThreePointArc(v1 - perp, v1 - unit * r, v1 + perp)

                faces.append(bd.make_face(seg_line.edges(), mode=bd.Mode.PRIVATE))

            # Single batch boolean union instead of N incremental unions
            if faces:
                bd.add(faces)
                if cfg.boundaryBehavior != "none":
                    # clip at boundary
                    with bd.Locations((modelX / 2, modelY / 2)):
                        bd.Rectangle(modelX, modelY, mode=bd.Mode.INTERSECT)
        bd.extrude(polySk.sketch, amount=modelZ)

        # The frame
        if cfg.includeFrame:
            with (
                bd.BuildSketch(polyPlane) as frameSk,
                bd.Locations((modelX / 2, modelY / 2)),
            ):
                bd.Rectangle(modelX, modelY)
                bd.Rectangle(
                    modelX - 2 * frameThickness,
                    modelY - 2 * frameThickness,
                    mode=bd.Mode.SUBTRACT,
                )
            bd.extrude(frameSk.sketch, amount=modelZ)
    assert builder.part is not None
    return builder.part


yaml = YAML()
config_path = Path("polyconfig.yaml")
cfg, raw_map = load_or_create_config(config_path)

polyPoints = genPoints2D(cfg)
print(f"{len(polyPoints)} points generated")
# for debugging:
for p in polyPoints:
    print(f"    {p}")

part = genModel(cfg, polyPoints)

show(part)  # For rapid debugging for now...

if __name__ == "__main__":
    filebase = f"{cfg.name}"
    print(f"attempting export of {filebase}")
    # bd.export_step(part, f"renders/{filebase}.step")
    bd.export_stl(part, f"renders/{filebase}.stl")
    print("export complete")
